import { ArrowLeft, ArrowRight, Database, LoaderCircle } from 'lucide-react'
import { useState } from 'react'
import { Button } from '~/components/ui/button'
import { createSourceFn, profileSourceFn, testSourceConnectionFn } from '~/server/api'
import type { CreateSourceInput } from '~/server/onto-api.service'

const fields = 'w-full rounded-md border border-input bg-background px-3 py-2 text-sm'
const steps = ['Choose database', 'Test connection', 'Review schemas']

export function AddSourceWizard({
  onCancel,
  onSaved,
}: {
  onCancel: () => void
  onSaved: (sourceId: string) => Promise<void>
}) {
  const [step, setStep] = useState(0)
  const [dialect, setDialect] = useState<CreateSourceInput['dialect']>('postgres')
  const [name, setName] = useState('')
  const [dsn, setDsn] = useState('')
  const [clickhouse, setClickhouse] = useState({
    host: '',
    port: '8123',
    database: 'default',
    username: 'default',
    password: '',
  })
  const [schemas, setSchemas] = useState<string[]>([])
  const [selected, setSelected] = useState<string[]>([])
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  const input: CreateSourceInput = {
    name: name.trim(),
    dialect,
    ...(dialect === 'postgres'
      ? { dsn: dsn.trim() }
      : {
          clickhouseConfig: {
            ...clickhouse,
            host: clickhouse.host.trim(),
            database: clickhouse.database.trim(),
            port: Number(clickhouse.port),
          },
        }),
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (busy) return
    setError('')
    if (step === 0) {
      setStep(1)
      return
    }
    setBusy(step === 1 ? 'Testing connection…' : 'Saving source…')
    let savedId: string | undefined
    try {
      if (step === 1) {
        const result = await testSourceConnectionFn({ data: input })
        if (!result.ok) {
          setError(result.error)
          return
        }
        setSchemas(result.schemas)
        setSelected(result.schemas)
        setStep(2)
        return
      }
      const result = await createSourceFn({ data: { ...input, schemas: selected } })
      if (!result.ok) {
        setError(result.error)
        return
      }
      savedId = result.data.id
      setBusy('Reading schema…')
      await profileSourceFn({ data: { sourceId: savedId } })
    } catch {
      if (!savedId) setError('The request could not be completed. Try again.')
    } finally {
      if (savedId) await onSaved(savedId)
      setBusy('')
    }
  }

  return (
    <form
      onSubmit={submit}
      className="max-w-2xl space-y-6 rounded-xl border border-border bg-card p-5 sm:p-7"
    >
      <ol aria-label="Connection setup" className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
        {steps.map((label, index) => (
          <li
            key={label}
            aria-current={index === step ? 'step' : undefined}
            className={index === step ? 'font-semibold' : 'text-muted-foreground'}
          >
            {index + 1}. {label}
          </li>
        ))}
      </ol>
      <h2 className="text-xl font-semibold">{steps[step]}</h2>
      {step === 0 && (
        <fieldset className="grid gap-3 sm:grid-cols-2">
          <legend className="sr-only">Database type</legend>
          {(['postgres', 'clickhouse'] as const).map((option) => (
            <label
              key={option}
              className={`flex cursor-pointer items-center gap-2 rounded-lg border p-4 text-sm font-medium ${dialect === option ? 'border-primary bg-muted/50' : 'border-border'}`}
            >
              <input
                type="radio"
                name="database-type"
                checked={dialect === option}
                onChange={() => setDialect(option)}
              />
              <Database className="h-4 w-4" aria-hidden="true" />
              {option === 'postgres' ? 'PostgreSQL' : 'ClickHouse'}
            </label>
          ))}
        </fieldset>
      )}
      {step === 1 && (
        <fieldset disabled={Boolean(busy)} className="space-y-4">
          <label className="block space-y-1.5 text-sm font-medium">
            <span>Source name</span>
            <input
              className={fields}
              required
              maxLength={160}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          {dialect === 'postgres' ? (
            <label className="block space-y-1.5 text-sm font-medium">
              <span>PostgreSQL connection string</span>
              <input
                type="password"
                autoComplete="off"
                className={fields}
                required
                value={dsn}
                onChange={(event) => setDsn(event.target.value)}
              />
            </label>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {(['host', 'port', 'database', 'username', 'password'] as const).map((field) => (
                <label key={field} className="block space-y-1.5 text-sm font-medium capitalize">
                  <span>{field}</span>
                  <input
                    className={fields}
                    required={field !== 'password'}
                    type={field === 'password' ? 'password' : field === 'port' ? 'number' : 'text'}
                    min={field === 'port' ? 1 : undefined}
                    max={field === 'port' ? 65535 : undefined}
                    autoComplete="off"
                    value={clickhouse[field]}
                    onChange={(event) =>
                      setClickhouse({ ...clickhouse, [field]: event.target.value })
                    }
                  />
                </label>
              ))}
            </div>
          )}
          <p className="text-sm text-muted-foreground">
            Use a database account with read access to the data you want to query.
          </p>
        </fieldset>
      )}
      {step === 2 && (
        <fieldset disabled={Boolean(busy)} className="space-y-2">
          <legend className="mb-2 text-sm text-muted-foreground">
            Choose which schemas to include in your business model.
          </legend>
          {schemas.length === 0 && (
            <p className="text-sm">
              The connection worked, but it found no schemas with visible tables.
            </p>
          )}
          {schemas.map((schema) => (
            <label
              key={schema}
              className="flex items-center gap-3 rounded-md border border-border p-3 text-sm"
            >
              <input
                type="checkbox"
                checked={selected.includes(schema)}
                onChange={(event) => {
                  setSelected(
                    event.target.checked
                      ? [...selected, schema]
                      : selected.filter((item) => item !== schema),
                  )
                }}
              />
              {schema}
            </label>
          ))}
        </fieldset>
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Button
          type="button"
          variant="ghost"
          disabled={Boolean(busy)}
          onClick={() => {
            setError('')
            if (step > 0) setStep(step - 1)
            else onCancel()
          }}
        >
          {step > 0 && <ArrowLeft className="h-4 w-4" />}
          {step ? 'Back' : 'Cancel'}
        </Button>
        <Button type="submit" disabled={Boolean(busy) || (step === 2 && selected.length === 0)}>
          {busy && <LoaderCircle className="h-4 w-4 animate-spin" />}
          {busy || ['Continue', 'Test connection', 'Save data source'][step]}
          {!busy && <ArrowRight className="h-4 w-4" />}
        </Button>
      </div>
    </form>
  )
}
