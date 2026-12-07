import { createFileRoute } from '@tanstack/react-router'
import { useEffect, useState } from 'react'
import { ApiKeysSection } from '~/components/settings/api-keys-section'
import { OpenRouterModelPicker } from '~/components/settings/openrouter-model-picker'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import {
  type ProviderSettings,
  getProviderSettingsFn,
  saveOpenRouterModelFn,
  saveProviderSettingsFn,
} from '~/server/api'

export const Route = createFileRoute('/settings')({ component: SettingsPage })

const providerNames = {
  google: 'Google Gemini',
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  openrouter: 'OpenRouter',
  openai_compatible: 'OpenAI-compatible (LiteLLM, vLLM, Ollama)',
}

type Provider = keyof typeof providerNames

function missingSetup(provider: Provider): string {
  return provider === 'openai_compatible' ? 'Base URL not set' : 'API key missing'
}

function SettingsPage() {
  const [settings, setSettings] = useState<ProviderSettings | null>(null)
  const [provider, setProvider] = useState<Provider | ''>('')
  const [model, setModel] = useState('')
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)

  function setFromServer(value: ProviderSettings) {
    setSettings(value)
    const selection = value.generation_model ?? ''
    const separator = selection.indexOf(':')
    setProvider(separator > 0 ? (selection.slice(0, separator) as Provider) : '')
    setModel(separator > 0 ? selection.slice(separator + 1) : '')
  }

  async function load() {
    setLoading(true)
    setError('')
    try {
      const result = await getProviderSettingsFn()
      if (result) setFromServer(result)
      else setError('Provider settings are unavailable.')
    } catch {
      setError('Provider settings are unavailable.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setStatus('')
    setError('')
    try {
      const result = await saveProviderSettingsFn({
        data: { provider: provider || null, model: provider ? model.trim() : null },
      })
      if (result.settings) {
        setFromServer(result.settings)
        setStatus('Provider settings saved.')
      } else setError(result.error ?? 'Could not save provider settings.')
    } catch {
      setError('Could not save provider settings. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-5 py-8 lg:px-8">
      <h1 className="text-2xl">Settings</h1>
      <section
        id="generation"
        className="max-w-2xl space-y-5 rounded-xl border border-border p-5 sm:p-6"
      >
        <div>
          <h2 className="font-semibold">Generation model</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Choose the provider and model this workspace uses to draft business models and generate
            SQL for connected sources.
          </p>
        </div>
        {loading && (
          <p role="status" className="text-sm text-muted-foreground">
            Loading provider settings…
          </p>
        )}
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        {!settings && !loading && (
          <Button variant="outline" onClick={() => void load()}>
            Retry
          </Button>
        )}
        {settings && (
          <form onSubmit={save} className="space-y-4">
            <label className="block space-y-1.5 text-sm font-medium">
              <span>Generation provider</span>
              <select
                className="block w-full rounded-md border border-input bg-background px-3 py-2"
                value={provider}
                onChange={(event) => {
                  setProvider(event.target.value as Provider | '')
                  setModel('')
                  setStatus('')
                }}
              >
                <option value="">Server default</option>
                {settings.providers.map((item) => (
                  <option key={item.id} value={item.id} disabled={!item.configured}>
                    {providerNames[item.id]}
                    {item.configured ? '' : ` (${missingSetup(item.id)})`}
                  </option>
                ))}
              </select>
            </label>
            {provider === 'openrouter' ? (
              <OpenRouterModelPicker
                kind="generation"
                label="OpenRouter generation model"
                model={model}
                disabled={busy}
                onChange={(value) => {
                  setModel(value)
                  setStatus('')
                }}
              />
            ) : provider ? (
              <label className="block space-y-1.5 text-sm font-medium">
                <span>Provider model ID</span>
                <input
                  required
                  maxLength={160}
                  value={model}
                  placeholder={
                    provider === 'openai_compatible'
                      ? 'e.g. gpt-4o or ollama/qwen2.5-coder'
                      : undefined
                  }
                  onChange={(event) => setModel(event.target.value)}
                  className="block w-full rounded-md border border-input bg-background px-3 py-2"
                />
                {provider === 'openai_compatible' && (
                  <span className="block text-xs font-normal text-muted-foreground">
                    The model name your server exposes, such as a LiteLLM model alias. The server
                    address is set with <code>OPENAI_COMPATIBLE_BASE_URL</code>.
                  </span>
                )}
              </label>
            ) : (
              <dl className="space-y-1 text-sm text-muted-foreground">
                <div className="flex flex-wrap gap-2">
                  <dt>SQL generation</dt>
                  <dd>
                    <code>{settings.default_sql_model}</code>
                  </dd>
                </div>
                <div className="flex flex-wrap gap-2">
                  <dt>Model drafting</dt>
                  <dd>
                    <code>{settings.default_draft_model}</code>
                  </dd>
                </div>
              </dl>
            )}
            <div className="flex flex-wrap gap-2">
              {settings.providers.map((item) => (
                <Badge key={item.id} variant={item.configured ? 'success' : 'outline'}>
                  {providerNames[item.id]} ·{' '}
                  {item.configured ? 'Configured' : missingSetup(item.id)}
                </Badge>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">
              Manage API keys and server addresses on your meaningbase server.
            </p>
            <div className="flex items-center gap-3">
              <Button disabled={busy || Boolean(provider && !model.trim())}>
                {busy ? 'Saving…' : 'Save provider'}
              </Button>
              {status && (
                <span role="status" className="text-sm text-muted-foreground">
                  {status}
                </span>
              )}
            </div>
          </form>
        )}
      </section>
      {settings && (
        <>
          <OpenRouterModelSettings settings={settings} kind="decision" />
          <OpenRouterModelSettings settings={settings} kind="reranker" />
        </>
      )}
      <ApiKeysSection />
    </div>
  )
}

const defaultDecisionProviderNames = {
  gemini: 'Google Gemini',
  openrouter: 'OpenRouter',
  typesafe: 'TypeSafe',
}

const openRouterSettings = {
  decision: {
    title: 'Decision model (System One)',
    label: 'Decision model',
    description:
      'Checks answerability and read-only intent before SQL generation. It also scores how relevant each ontology item is.',
    empty: 'Server default',
  },
  reranker: {
    title: 'Reranker',
    label: 'Reranker',
    description:
      'Optionally shortlist the ontology items most relevant to each question before the decision check.',
    empty: 'Off',
  },
} as const

function OpenRouterModelSettings({
  settings,
  kind,
}: {
  settings: ProviderSettings
  kind: keyof typeof openRouterSettings
}) {
  const section = openRouterSettings[kind]
  const [savedModel, setSavedModel] = useState(
    (kind === 'decision' ? settings.decision_model : settings.rerank_model) ?? '',
  )
  const [model, setModel] = useState(savedModel)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')

  function changeModel(value: string) {
    setModel(value)
    setStatus('')
    setError('')
  }

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setStatus('')
    setError('')
    try {
      const result = await saveOpenRouterModelFn({ data: { kind, model: model.trim() || null } })
      if (result.settings) {
        const selected =
          (kind === 'decision' ? result.settings.decision_model : result.settings.rerank_model) ??
          ''
        setSavedModel(selected)
        setModel(selected)
        setStatus(`${section.label} saved.`)
      } else {
        setError(result.error ?? 'Could not save your selection.')
      }
    } catch {
      setError('Could not save your selection. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section id={kind} className="max-w-2xl space-y-4 rounded-xl border border-border p-5 sm:p-6">
      <div>
        <h2 className="font-semibold">{section.title}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{section.description}</p>
      </div>
      <form onSubmit={save} className="space-y-4">
        {settings.openrouter_configured ? (
          <OpenRouterModelPicker
            kind={kind}
            label={section.label}
            emptyLabel={section.empty}
            model={model}
            disabled={busy}
            onChange={changeModel}
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            Set <code>OPENROUTER_API_KEY</code> on the server to choose a model via OpenRouter.
          </p>
        )}
        {kind === 'decision' && !model && (
          <p className="text-sm text-muted-foreground">
            Server default uses {defaultDecisionProviderNames[settings.default_decision_provider]}{' '}
            with <code>{settings.default_decision_model}</code>.
            {!settings.default_decision_configured &&
              ' The server is using local checks because this provider has no API key.'}
          </p>
        )}
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Button
            disabled={
              busy ||
              model.trim() === savedModel ||
              Boolean(model && !settings.openrouter_configured)
            }
          >
            {busy ? 'Saving…' : `Save ${section.label.toLowerCase()}`}
          </Button>
          {model && (
            <Button type="button" variant="outline" disabled={busy} onClick={() => changeModel('')}>
              {kind === 'decision' ? 'Use server default' : 'Turn off reranker'}
            </Button>
          )}
          {status && (
            <span role="status" className="text-sm text-muted-foreground">
              {status}
            </span>
          )}
        </div>
      </form>
    </section>
  )
}
