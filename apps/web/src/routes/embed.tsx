import { createFileRoute } from '@tanstack/react-router'
import { AlertCircle, KeyRound, Loader2, RefreshCw, Sparkles, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { VercelChat } from '~/components/chat/vercel-chat'
import { Button } from '~/components/ui/button'
import {
  type EmbedAppearanceConfig,
  type EmbedRadius,
  type EmbedSurfaceMode,
  type EmbedThemeMode,
  type MeaningbaseConfigMessage,
  type MeaningbaseEmbedEvent,
  type MeaningbaseHostMessage,
  type MeaningbaseInitMessage,
  buildEmbedThemeStyle,
  resolveEmbedTheme,
  sanitizeHexColor,
  sanitizeLogoUrl,
} from '~/lib/embed-theme'
import { cn } from '~/lib/utils'

interface EmbedSearch {
  version?: string
  mode?: EmbedSurfaceMode
  theme?: EmbedThemeMode
  accent?: string
  radius?: EmbedRadius
  title?: string
  welcome?: string
  placeholder?: string
  logo?: string
  hideSql?: boolean
  hideTrace?: boolean
  hideBranding?: boolean
}

interface EmbedBootstrapContext {
  end_tenant_id: string
  end_user_id: string | null
  version_id: string | null
  version_num: number | null
  source_name: string
  dialect: 'postgres' | 'clickhouse' | null
  starter_questions: Array<string>
  concepts_count: number
}

function asString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() !== '' ? value.trim() : undefined
}

function asBool(value: unknown): boolean | undefined {
  if (value === true || value === 'true' || value === '1' || value === 1) return true
  if (value === false || value === 'false' || value === '0' || value === 0) return false
  return undefined
}

function asMode(value: unknown): EmbedSurfaceMode | undefined {
  return value === 'inline' || value === 'drawer' || value === 'popup' ? value : undefined
}

function asTheme(value: unknown): EmbedThemeMode | undefined {
  return value === 'light' || value === 'dark' || value === 'system' ? value : undefined
}

function asRadius(value: unknown): EmbedRadius | undefined {
  return value === 'none' || value === 'sm' || value === 'md' || value === 'lg' || value === 'xl'
    ? value
    : undefined
}

function readTokenFromHash(): string | null {
  if (typeof window === 'undefined' || !window.location.hash) return null
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''))
  const token = params.get('token')?.trim()
  return token || null
}

function postToParent(event: MeaningbaseEmbedEvent) {
  if (typeof window === 'undefined' || window.parent === window) return
  window.parent.postMessage(event, '*')
}

export const Route = createFileRoute('/embed')({
  validateSearch: (search: Record<string, unknown>): EmbedSearch => ({
    version: asString(search.version),
    mode: asMode(search.mode),
    theme: asTheme(search.theme),
    accent: asString(search.accent),
    radius: asRadius(search.radius),
    title: asString(search.title),
    welcome: asString(search.welcome),
    placeholder: asString(search.placeholder),
    logo: asString(search.logo),
    hideSql: asBool(search.hideSql),
    hideTrace: asBool(search.hideTrace),
    hideBranding: asBool(search.hideBranding),
  }),
  component: EmbedPage,
})

function EmbedPage() {
  const search = Route.useSearch()
  const [token, setToken] = useState<string | null>(null)
  const [versionId, setVersionId] = useState<string | undefined>(search.version)
  const [config, setConfig] = useState<EmbedAppearanceConfig>(() => ({
    mode: search.mode ?? 'inline',
    theme: search.theme ?? 'light',
    accent: search.accent,
    radius: search.radius ?? 'md',
    title: search.title,
    welcomeMessage: search.welcome,
    placeholder: search.placeholder,
    logoUrl: search.logo,
    hideSql: search.hideSql ?? true,
    hideTrace: search.hideTrace ?? true,
    hideBranding: search.hideBranding ?? false,
    expanded: false,
  }))
  const [context, setContext] = useState<EmbedBootstrapContext | null>(null)
  const [status, setStatus] = useState<'waiting' | 'loading' | 'ready' | 'expired' | 'error'>(
    'waiting',
  )
  const [errorDetail, setErrorDetail] = useState<string>('')
  const [waitingTooLong, setWaitingTooLong] = useState(false)
  const [systemDark, setSystemDark] = useState(false)

  // Keep query-string updates synced when parent re-renders preview iframe URL
  useEffect(() => {
    setVersionId((prev) => search.version ?? prev)
    setConfig((prev) => ({
      ...prev,
      mode: search.mode ?? prev.mode ?? 'inline',
      theme: search.theme ?? prev.theme ?? 'light',
      accent: search.accent ?? prev.accent,
      radius: search.radius ?? prev.radius ?? 'md',
      title: search.title ?? prev.title,
      welcomeMessage: search.welcome ?? prev.welcomeMessage,
      placeholder: search.placeholder ?? prev.placeholder,
      logoUrl: search.logo ?? prev.logoUrl,
      hideSql: search.hideSql ?? prev.hideSql ?? true,
      hideTrace: search.hideTrace ?? prev.hideTrace ?? true,
      hideBranding: search.hideBranding ?? prev.hideBranding ?? false,
    }))
  }, [search])

  // Track OS color scheme when theme === 'system'
  useEffect(() => {
    if (typeof window === 'undefined') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    setSystemDark(mq.matches)
    const onChange = (event: MediaQueryListEvent) => setSystemDark(event.matches)
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [])

  // Bootstrap from URL hash (never query string) + listen for host postMessage handoff
  useEffect(() => {
    const hashToken = readTokenFromHash()
    if (hashToken) {
      setToken(hashToken)
      // Scrub token from address bar hash once held in memory
      try {
        window.history.replaceState(null, '', window.location.pathname + window.location.search)
      } catch {
        // Ignore sandboxed iframe history restrictions
      }
    }

    function onMessage(event: MessageEvent<unknown>) {
      const data = event.data as Partial<MeaningbaseHostMessage> | null
      if (!data || typeof data !== 'object' || typeof data.type !== 'string') return

      if (data.type === 'meaningbase:init' && typeof data.token === 'string' && data.token.trim()) {
        const msg = data as MeaningbaseInitMessage
        setToken(msg.token.trim())
        if (msg.versionId !== undefined) setVersionId(msg.versionId || undefined)
        setConfig((prev) => ({
          ...prev,
          ...(msg.mode !== undefined ? { mode: msg.mode } : {}),
          ...(msg.theme !== undefined ? { theme: msg.theme } : {}),
          ...(msg.accent !== undefined ? { accent: msg.accent } : {}),
          ...(msg.radius !== undefined ? { radius: msg.radius } : {}),
          ...(msg.title !== undefined ? { title: msg.title } : {}),
          ...(msg.welcomeTitle !== undefined ? { welcomeTitle: msg.welcomeTitle } : {}),
          ...(msg.welcomeMessage !== undefined ? { welcomeMessage: msg.welcomeMessage } : {}),
          ...(msg.placeholder !== undefined ? { placeholder: msg.placeholder } : {}),
          ...(msg.logoUrl !== undefined ? { logoUrl: msg.logoUrl } : {}),
          ...(msg.hideSql !== undefined ? { hideSql: msg.hideSql } : {}),
          ...(msg.hideTrace !== undefined ? { hideTrace: msg.hideTrace } : {}),
          ...(msg.hideBranding !== undefined ? { hideBranding: msg.hideBranding } : {}),
          ...(msg.expanded !== undefined ? { expanded: msg.expanded } : {}),
          ...(msg.starterQuestions !== undefined ? { starterQuestions: msg.starterQuestions } : {}),
        }))
        return
      }

      if (
        data.type === 'meaningbase:token' &&
        typeof data.token === 'string' &&
        data.token.trim()
      ) {
        setToken(data.token.trim())
        return
      }

      if (data.type === 'meaningbase:config') {
        const msg = data as MeaningbaseConfigMessage
        if (msg.versionId !== undefined) setVersionId(msg.versionId || undefined)
        setConfig((prev) => ({
          ...prev,
          ...(msg.mode !== undefined ? { mode: msg.mode } : {}),
          ...(msg.theme !== undefined ? { theme: msg.theme } : {}),
          ...(msg.accent !== undefined ? { accent: msg.accent } : {}),
          ...(msg.radius !== undefined ? { radius: msg.radius } : {}),
          ...(msg.title !== undefined ? { title: msg.title } : {}),
          ...(msg.welcomeTitle !== undefined ? { welcomeTitle: msg.welcomeTitle } : {}),
          ...(msg.welcomeMessage !== undefined ? { welcomeMessage: msg.welcomeMessage } : {}),
          ...(msg.placeholder !== undefined ? { placeholder: msg.placeholder } : {}),
          ...(msg.logoUrl !== undefined ? { logoUrl: msg.logoUrl } : {}),
          ...(msg.hideSql !== undefined ? { hideSql: msg.hideSql } : {}),
          ...(msg.hideTrace !== undefined ? { hideTrace: msg.hideTrace } : {}),
          ...(msg.hideBranding !== undefined ? { hideBranding: msg.hideBranding } : {}),
          ...(msg.expanded !== undefined ? { expanded: msg.expanded } : {}),
          ...(msg.starterQuestions !== undefined ? { starterQuestions: msg.starterQuestions } : {}),
        }))
      }
    }

    window.addEventListener('message', onMessage)
    postToParent({ type: 'meaningbase:ready' })
    return () => window.removeEventListener('message', onMessage)
  }, [])

  // Show helpful hint if opened directly without a parent sending a token
  useEffect(() => {
    if (token) {
      setWaitingTooLong(false)
      return
    }
    const timer = window.setTimeout(() => setWaitingTooLong(true), 2200)
    return () => window.clearTimeout(timer)
  }, [token])

  const loadContext = useCallback(async (activeToken: string, activeVersion?: string) => {
    setStatus('loading')
    setErrorDetail('')
    const query = activeVersion ? `?version_id=${encodeURIComponent(activeVersion)}` : ''
    try {
      const response = await fetch(`/api/embed-context${query}`, {
        headers: { 'X-Embed-Token': activeToken },
      })
      if (response.status === 401) {
        setStatus('expired')
        setErrorDetail('Your analytics session expired. Requesting a fresh token…')
        postToParent({ type: 'meaningbase:token_expired' })
        return
      }
      if (!response.ok) {
        const payload = (await response.json().catch(() => ({}))) as { detail?: unknown }
        setStatus('error')
        setErrorDetail(
          typeof payload.detail === 'string'
            ? payload.detail
            : 'This analytics view is not available for your account.',
        )
        return
      }
      const data = (await response.json()) as EmbedBootstrapContext
      setContext(data)
      setStatus('ready')
    } catch {
      setStatus('error')
      setErrorDetail('Unable to reach the analytics service. Please try again.')
    }
  }, [])

  useEffect(() => {
    if (!token) return
    void loadContext(token, versionId)
  }, [token, versionId, loadContext])

  const resolvedTheme: 'light' | 'dark' = useMemo(() => {
    if (config.theme === 'system') return systemDark ? 'dark' : 'light'
    return resolveEmbedTheme(config.theme)
  }, [config.theme, systemDark])

  const themeStyle = useMemo(
    () =>
      buildEmbedThemeStyle({
        resolvedTheme,
        accent: sanitizeHexColor(config.accent) ?? undefined,
        radius: config.radius,
      }),
    [resolvedTheme, config.accent, config.radius],
  )

  const mode: EmbedSurfaceMode = config.mode ?? 'inline'
  const isCompact = mode === 'popup' || (mode === 'drawer' && !config.expanded)
  const isInIframe = typeof window !== 'undefined' && window.parent !== window

  const handleToggleExpand = useCallback(() => {
    const next = !config.expanded
    setConfig((prev) => ({ ...prev, expanded: next }))
    postToParent({ type: 'meaningbase:toggle_expand', expanded: next })
  }, [config.expanded])

  const handleClose = useCallback(() => {
    postToParent({ type: 'meaningbase:close' })
  }, [])

  const handleAuthError = useCallback(() => {
    setStatus('expired')
    setErrorDetail('Your session token expired. Requesting a fresh token from your app…')
    postToParent({ type: 'meaningbase:token_expired' })
  }, [])

  const starters =
    config.starterQuestions && config.starterQuestions.length > 0
      ? config.starterQuestions
      : (context?.starter_questions ?? [])

  const headerTitle = config.title || context?.source_name || 'Data Assistant'

  return (
    <div
      style={themeStyle}
      className={cn(
        'h-dvh w-full overflow-hidden bg-background text-foreground antialiased',
        resolvedTheme === 'dark' && 'dark',
      )}
    >
      {status === 'ready' && token && context ? (
        <VercelChat
          embedToken={token}
          tenant={context.end_tenant_id}
          versionId={context.version_id ?? undefined}
          dialect={context.dialect ?? undefined}
          sourceLabel={context.source_name}
          starterQuestions={starters}
          hideSql={config.hideSql ?? true}
          hideTrace={config.hideTrace ?? true}
          compact={isCompact}
          welcomeTitle={config.welcomeTitle}
          welcomeMessage={config.welcomeMessage}
          placeholder={config.placeholder ?? `Ask about ${context.source_name}…`}
          showBranding={!config.hideBranding}
          onAuthError={handleAuthError}
          onAnswered={({ question }) => postToParent({ type: 'meaningbase:answered', question })}
          embedHeader={{
            title: headerTitle,
            subtitle: mode === 'inline' ? `Scoped to ${context.end_tenant_id}` : undefined,
            tenantBadge: mode !== 'inline' ? context.end_tenant_id : undefined,
            logoUrl: sanitizeLogoUrl(config.logoUrl),
            expanded: config.expanded,
            onToggleExpand: mode !== 'inline' && isInIframe ? handleToggleExpand : undefined,
            onClose: mode !== 'inline' && isInIframe ? handleClose : undefined,
          }}
          className="h-dvh w-full rounded-none border-0"
        />
      ) : (
        <div className="flex h-dvh flex-col bg-background">
          {mode !== 'inline' && isInIframe && (
            <div className="flex items-center justify-between border-b border-border bg-card px-4 py-3">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <Sparkles className="h-4 w-4 text-primary" />
                <span>{config.title || 'Data Assistant'}</span>
              </div>
              <button
                type="button"
                onClick={handleClose}
                aria-label="Close"
                className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          )}

          <div className="flex flex-1 flex-col items-center justify-center p-6 text-center">
            {status === 'waiting' && !waitingTooLong && (
              <div className="space-y-3">
                <Loader2 className="mx-auto h-6 w-6 animate-spin text-primary" />
                <p className="text-sm font-medium">Connecting your analytics session…</p>
              </div>
            )}

            {status === 'waiting' && waitingTooLong && (
              <div className="max-w-sm space-y-3 rounded-xl border border-border bg-card p-5 text-left">
                <div className="flex items-center gap-2 text-sm font-semibold">
                  <KeyRound className="h-4 w-4 text-primary" />
                  <span>Waiting for customer token</span>
                </div>
                <p className="text-xs leading-relaxed text-muted-foreground">
                  This embedded chat expects a scoped <code>X-Embed-Token</code> via{' '}
                  <code>postMessage</code> from its host page (or <code>#token=&lt;jwt&gt;</code>{' '}
                  for local preview).
                </p>
              </div>
            )}

            {status === 'loading' && (
              <div className="space-y-3">
                <Loader2 className="mx-auto h-6 w-6 animate-spin text-primary" />
                <p className="text-sm font-medium">Verifying access…</p>
              </div>
            )}

            {(status === 'expired' || status === 'error') && (
              <div className="max-w-sm space-y-3 rounded-xl border border-border bg-card p-5">
                <AlertCircle className="mx-auto h-6 w-6 text-destructive" />
                <p className="text-sm font-semibold">
                  {status === 'expired' ? 'Session expired' : 'Unable to open analytics'}
                </p>
                <p className="text-xs leading-relaxed text-muted-foreground">{errorDetail}</p>
                {token && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => void loadContext(token, versionId)}
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    Try again
                  </Button>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
