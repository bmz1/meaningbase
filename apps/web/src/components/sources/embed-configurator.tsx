import { Link } from '@tanstack/react-router'
import {
  Check,
  Code2,
  Copy,
  ExternalLink,
  KeyRound,
  LayoutPanelLeft,
  Loader2,
  MessageSquare,
  PanelRight,
  Sparkles,
} from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  MeaningbaseDrawer,
  MeaningbaseInline,
  MeaningbasePopup,
} from '~/components/embed/meaningbase-embed'
import { Button } from '~/components/ui/button'
import { type EmbedSurfaceMode, type EmbedThemeMode, sanitizeHexColor } from '~/lib/embed-theme'
import { cn } from '~/lib/utils'
import { type CustomerList, listCustomersFn, startCustomerPreviewFn } from '~/server/api'

const ACCENT_PRESETS = [
  { label: 'Indigo', hex: '#4f46e5' },
  { label: 'Emerald', hex: '#059669' },
  { label: 'Sky', hex: '#0284c7' },
  { label: 'Amber', hex: '#d97706' },
  { label: 'Rose', hex: '#e11d48' },
  { label: 'Slate', hex: '#0f172a' },
]

type BackendLang = 'node' | 'python' | 'curl'
type FrontendLang = 'react' | 'script' | 'iframe'

function CopyCodeBlock({ code, label }: { code: string; label: string }) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 1600)
    } catch {
      // Ignore clipboard failures
    }
  }

  return (
    <div className="relative overflow-hidden rounded-lg border border-border bg-muted/40">
      <div className="flex items-center justify-between border-b border-border bg-muted/60 px-3 py-1.5 text-[11px] text-muted-foreground">
        <span className="font-medium">{label}</span>
        <button
          type="button"
          onClick={() => void copy()}
          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium hover:bg-background hover:text-foreground"
        >
          {copied ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="max-h-64 overflow-auto p-3 font-mono text-[11px] leading-relaxed text-foreground">
        {code}
      </pre>
    </div>
  )
}

export function EmbedConfigurator({
  sourceId,
  sourceName,
  versionId,
  refreshKey,
}: {
  sourceId: string
  sourceName: string
  versionId: string
  refreshKey: number
}) {
  const [customers, setCustomers] = useState<CustomerList | null>(null)
  const [selectedCustomer, setSelectedCustomer] = useState<string>('')
  const [previewToken, setPreviewToken] = useState<string | null>(null)
  const [tokenLoading, setTokenLoading] = useState(false)
  const [tokenError, setTokenError] = useState('')

  const [mode, setMode] = useState<EmbedSurfaceMode>('drawer')
  const [side, setSide] = useState<'right' | 'left'>('right')
  const [theme, setTheme] = useState<EmbedThemeMode>('light')
  const [accent, setAccent] = useState('#4f46e5')
  const [title, setTitle] = useState(`${sourceName} Assistant`)
  const [hideSql, setHideSql] = useState(true)
  const [hideTrace, setHideTrace] = useState(true)
  const [hideBranding, setHideBranding] = useState(false)

  const [drawerOpen, setDrawerOpen] = useState(false)
  const [popupMounted, setPopupMounted] = useState(false)
  const [backendLang, setBackendLang] = useState<BackendLang>('node')
  const [frontendLang, setFrontendLang] = useState<FrontendLang>('react')

  const hostUrl =
    typeof window !== 'undefined' ? window.location.origin : 'https://analytics.yourapp.com'

  useEffect(() => {
    let active = true
    listCustomersFn({ data: { sourceId } })
      .then((res) => {
        if (!active) return
        if (res.ok) {
          setCustomers(res.data)
          const first = res.data.customers[0]?.id ?? ''
          setSelectedCustomer((prev) =>
            res.data.customers.some((c) => c.id === prev) ? prev : first,
          )
        }
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [sourceId, refreshKey])

  const mintPreviewToken = useCallback(
    async (customerId: string): Promise<string | null> => {
      if (!customerId) return null
      setTokenLoading(true)
      setTokenError('')
      try {
        const res = await startCustomerPreviewFn({ data: { sourceId, customerId } })
        if (!res.ok) {
          setTokenError(res.error)
          setPreviewToken(null)
          return null
        }
        setPreviewToken(res.token)
        return res.token
      } catch {
        setTokenError('Could not mint preview token.')
        setPreviewToken(null)
        return null
      } finally {
        setTokenLoading(false)
      }
    },
    [sourceId],
  )

  // Auto-mint when selected customer changes
  useEffect(() => {
    if (!selectedCustomer) {
      setPreviewToken(null)
      return
    }
    void mintPreviewToken(selectedCustomer)
  }, [selectedCustomer, mintPreviewToken])

  // Unmount floating popup when leaving popup mode
  useEffect(() => {
    if (mode !== 'popup') setPopupMounted(false)
    if (mode !== 'drawer') setDrawerOpen(false)
  }, [mode])

  const validAccent = sanitizeHexColor(accent) ?? '#4f46e5'
  const claimKey = customers?.column || 'tenant_id'
  const sampleCustomer = selectedCustomer || 'acme_corp'

  const backendSnippet = useMemo(() => {
    const apiBase = hostUrl.replace(':3000', ':8000')
    if (backendLang === 'python') {
      return `import httpx

# Call from your backend after authenticating the logged-in customer
resp = httpx.post(
    "${apiBase}/v1/embed/tokens",
    headers={"Authorization": f"Bearer {MEANINGBASE_API_KEY}"},
    json={
        "end_tenant_id": "${sampleCustomer}",
        "end_user_id": current_user.id,
        "claims": {"${claimKey}": "${sampleCustomer}"},
        "allowed_channels": ["embed_ui"],
        "ttl_seconds": 900,
    },
)
embed_token = resp.json()["token"]`
    }
    if (backendLang === 'curl') {
      return `curl -X POST "${apiBase}/v1/embed/tokens" \\
  -H "Authorization: Bearer $MEANINGBASE_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "end_tenant_id": "${sampleCustomer}",
    "claims": { "${claimKey}": "${sampleCustomer}" },
    "allowed_channels": ["embed_ui"],
    "ttl_seconds": 900
  }'`
    }
    return `// Run on your backend after authenticating the logged-in customer
const res = await fetch("${apiBase}/v1/embed/tokens", {
  method: "POST",
  headers: {
    "Authorization": \`Bearer \${process.env.MEANINGBASE_API_KEY}\`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    end_tenant_id: "${sampleCustomer}",
    end_user_id: user.id,
    claims: { "${claimKey}": "${sampleCustomer}" },
    allowed_channels: ["embed_ui"],
    ttl_seconds: 900,
  }),
});
const { token } = await res.json();`
  }, [backendLang, claimKey, hostUrl, sampleCustomer])

  const frontendSnippet = useMemo(() => {
    const commonProps = [
      `hostUrl="${hostUrl}"`,
      `token={embedToken}`,
      `versionId="${versionId}"`,
      `theme="${theme}"`,
      `accent="${validAccent}"`,
      `title="${title}"`,
      ...(hideSql ? ['hideSql'] : ['hideSql={false}']),
      ...(hideTrace ? ['hideTrace'] : ['hideTrace={false}']),
      ...(hideBranding ? ['hideBranding'] : []),
      `onTokenExpired={refreshEmbedToken}`,
    ]

    if (frontendLang === 'react') {
      if (mode === 'drawer') {
        return `import { useState } from "react"
import { MeaningbaseDrawer } from "@meaningbase/react"

export function AnalyticsButton({ embedToken, refreshEmbedToken }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>Ask AI</button>
      <MeaningbaseDrawer
        open={open}
        onOpenChange={setOpen}
        side="${side}"
        ${commonProps.join('\n        ')}
      />
    </>
  )
}`
      }
      if (mode === 'popup') {
        return `import { MeaningbasePopup } from "@meaningbase/react"

export function AnalyticsLauncher({ embedToken, refreshEmbedToken }) {
  return (
    <MeaningbasePopup
      position="bottom-${side}"
      launcherLabel="Ask AI"
      ${commonProps.join('\n      ')}
    />
  )
}`
      }
      return `import { MeaningbaseInline } from "@meaningbase/react"

export function AnalyticsTab({ embedToken, refreshEmbedToken }) {
  return (
    <MeaningbaseInline
      style={{ height: 640 }}
      ${commonProps.join('\n      ')}
    />
  )
}`
    }

    if (frontendLang === 'script') {
      const jsOpts = `{
    hostUrl: "${hostUrl}",
    token: embedToken,
    versionId: "${versionId}",
    theme: "${theme}",
    accent: "${validAccent}",
    title: "${title}",
    hideSql: ${hideSql},
    hideTrace: ${hideTrace},
    hideBranding: ${hideBranding},${
      mode === 'drawer'
        ? `\n    side: "${side}",\n    shortcut: "mod+k",`
        : mode === 'popup'
          ? `\n    position: "bottom-${side}",\n    launcherLabel: "Ask AI",`
          : ''
    }
    onTokenExpired: () => fetchFreshEmbedToken(),
  }`

      if (mode === 'inline') {
        return `<div id="meaningbase-analytics" style="height: 640px"></div>
<script src="${hostUrl}/embed.js"></script>
<script>
  Meaningbase.inline("#meaningbase-analytics", ${jsOpts});
</script>`
      }
      if (mode === 'popup') {
        return `<script src="${hostUrl}/embed.js"></script>
<script>
  Meaningbase.popup(${jsOpts});
</script>`
      }
      return `<button id="ask-ai-btn">Ask AI</button>
<script src="${hostUrl}/embed.js"></script>
<script>
  const drawer = Meaningbase.drawer(${jsOpts});
  document.getElementById("ask-ai-btn").onclick = () => drawer.open();
</script>`
    }

    // Raw iframe + postMessage
    return `<iframe
  id="meaningbase-frame"
  src="${hostUrl}/embed?mode=${mode}&version=${versionId}&theme=${theme}&accent=${encodeURIComponent(validAccent)}&hideSql=${hideSql}&hideTrace=${hideTrace}"
  style="width: 100%; height: 640px; border: 0; border-radius: 12px;"
  allow="clipboard-write"
></iframe>
<script>
  const frame = document.getElementById("meaningbase-frame");
  window.addEventListener("message", (event) => {
    if (event.origin !== "${hostUrl}") return;
    if (event.data?.type === "meaningbase:ready") {
      frame.contentWindow.postMessage({
        type: "meaningbase:init",
        token: embedToken,
        versionId: "${versionId}",
        title: "${title}",
        hideBranding: ${hideBranding},
      }, "${hostUrl}");
    }
  });
</script>`
  }, [
    frontendLang,
    hideBranding,
    hideSql,
    hideTrace,
    hostUrl,
    mode,
    side,
    theme,
    title,
    validAccent,
    versionId,
  ])

  const embedProps = {
    hostUrl,
    token: previewToken ?? '',
    versionId,
    theme,
    accent: validAccent,
    title,
    hideSql,
    hideTrace,
    hideBranding,
    onTokenExpired: () => {
      if (selectedCustomer) void mintPreviewToken(selectedCustomer)
    },
  }

  return (
    <div className="space-y-5 rounded-xl border border-border bg-card p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-semibold">Embed in your app</h3>
            <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[10px] font-semibold text-primary">
              Drawer · Popup · Inline
            </span>
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            Drop white-labeled, tenant-scoped analytics chat into your SaaS product as a slide-over
            drawer, floating launcher popup, or inline tab.
          </p>
        </div>

        <Link
          to="/settings"
          className="inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <KeyRound className="h-3.5 w-3.5" />
          Manage API keys
        </Link>
      </div>

      {/* Layout Mode Tabs */}
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {(
          [
            {
              id: 'drawer',
              label: 'Slide-over Drawer',
              desc: 'Full-height panel with 460px ↔ 760px expand for charts',
              icon: PanelRight,
            },
            {
              id: 'popup',
              label: 'Floating Popup',
              desc: 'Corner launcher pill with 1-click dock to drawer',
              icon: MessageSquare,
            },
            {
              id: 'inline',
              label: 'Inline Panel',
              desc: 'Frameless embed inside an Analytics tab or page',
              icon: LayoutPanelLeft,
            },
          ] as const
        ).map((item) => {
          const Icon = item.icon
          const active = mode === item.id
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setMode(item.id)}
              className={cn(
                'flex items-start gap-2.5 rounded-xl border p-3 text-left transition-all',
                active
                  ? 'border-primary bg-primary/5 ring-1 ring-primary/30'
                  : 'border-border hover:bg-muted/50',
              )}
            >
              <Icon
                className={cn(
                  'mt-0.5 h-4 w-4 shrink-0',
                  active ? 'text-primary' : 'text-muted-foreground',
                )}
              />
              <span className="min-w-0">
                <span className="block text-xs font-semibold">{item.label}</span>
                <span className="mt-0.5 block text-[11px] text-muted-foreground">{item.desc}</span>
              </span>
            </button>
          )
        })}
      </div>

      {/* Appearance & Preview Controls */}
      <div className="grid grid-cols-1 gap-4 rounded-xl border border-border bg-muted/20 p-4 md:grid-cols-2">
        <div className="space-y-3">
          {customers && customers.customers.length > 0 && (
            <label className="block space-y-1 text-xs">
              <span className="font-medium text-muted-foreground">Preview as customer</span>
              <select
                value={selectedCustomer}
                onChange={(event) => setSelectedCustomer(event.target.value)}
                className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 text-xs"
              >
                {customers.customers.slice(0, 25).map((customer) => (
                  <option key={customer.id} value={customer.id}>
                    {customer.id} ({customer.rows.toLocaleString()} rows)
                  </option>
                ))}
              </select>
            </label>
          )}

          <label className="block space-y-1 text-xs">
            <span className="font-medium text-muted-foreground">Assistant title</span>
            <input
              type="text"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              maxLength={60}
              className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 text-xs"
            />
          </label>

          <div className="flex flex-wrap items-center gap-3">
            <div className="space-y-1 text-xs">
              <span className="block font-medium text-muted-foreground">Theme</span>
              <div className="inline-flex rounded-md border border-border bg-background p-0.5">
                {(['light', 'dark', 'system'] as const).map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setTheme(t)}
                    className={cn(
                      'rounded px-2.5 py-1 text-[11px] font-medium capitalize',
                      theme === t
                        ? 'bg-primary text-primary-foreground'
                        : 'text-muted-foreground hover:text-foreground',
                    )}
                  >
                    {t}
                  </button>
                ))}
              </div>
            </div>

            {mode !== 'inline' && (
              <div className="space-y-1 text-xs">
                <span className="block font-medium text-muted-foreground">Anchor side</span>
                <div className="inline-flex rounded-md border border-border bg-background p-0.5">
                  {(['right', 'left'] as const).map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => setSide(s)}
                      className={cn(
                        'rounded px-2.5 py-1 text-[11px] font-medium capitalize',
                        side === s
                          ? 'bg-primary text-primary-foreground'
                          : 'text-muted-foreground hover:text-foreground',
                      )}
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="space-y-3">
          <div className="space-y-1.5 text-xs">
            <span className="block font-medium text-muted-foreground">Brand accent</span>
            <div className="flex flex-wrap items-center gap-2">
              {ACCENT_PRESETS.map((preset) => (
                <button
                  key={preset.hex}
                  type="button"
                  title={preset.label}
                  aria-label={`Accent ${preset.label}`}
                  onClick={() => setAccent(preset.hex)}
                  style={{ backgroundColor: preset.hex }}
                  className={cn(
                    'h-6 w-6 rounded-full border-2 transition-transform hover:scale-110',
                    validAccent.toLowerCase() === preset.hex
                      ? 'border-foreground ring-2 ring-ring/40'
                      : 'border-transparent',
                  )}
                />
              ))}
              <input
                type="text"
                aria-label="Custom accent hex"
                value={accent}
                onChange={(event) => setAccent(event.target.value)}
                className="w-24 rounded-md border border-input bg-background px-2 py-1 font-mono text-xs"
                placeholder="#4f46e5"
              />
            </div>
          </div>

          <div className="space-y-2 pt-1 text-xs">
            <span className="block font-medium text-muted-foreground">Customer visibility</span>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={hideSql}
                onChange={(event) => setHideSql(event.target.checked)}
              />
              <span>Hide SQL & provenance tabs from end-customers</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={hideTrace}
                onChange={(event) => setHideTrace(event.target.checked)}
              />
              <span>Hide internal reasoning trace (show clean status pill)</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={hideBranding}
                onChange={(event) => setHideBranding(event.target.checked)}
              />
              <span>White-label (hide “meaningbase” footer badge)</span>
            </label>
          </div>
        </div>
      </div>

      {/* Live Interactive Preview Stage */}
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold">
            <Sparkles className="h-3.5 w-3.5 text-primary" />
            <span>Live interactive preview</span>
            {selectedCustomer && (
              <span className="rounded-full border border-border bg-muted px-2 py-0.5 font-mono text-[10px] font-normal text-muted-foreground">
                {selectedCustomer}
              </span>
            )}
          </div>
          {previewToken && (
            <a
              href={`${hostUrl}/embed?mode=${mode}&version=${encodeURIComponent(versionId)}&theme=${theme}&accent=${encodeURIComponent(validAccent)}&title=${encodeURIComponent(title)}&hideSql=${hideSql}&hideTrace=${hideTrace}&hideBranding=${hideBranding}#token=${encodeURIComponent(previewToken)}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              Open frameless tab
              <ExternalLink className="h-3 w-3" />
            </a>
          )}
        </div>

        {tokenError && (
          <p
            role="alert"
            className="rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive"
          >
            {tokenError}
          </p>
        )}

        {tokenLoading ? (
          <div className="flex items-center gap-2 rounded-xl border border-border bg-muted/20 p-6 text-xs text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            <span>Minting short-lived preview token for {selectedCustomer}…</span>
          </div>
        ) : !previewToken ? (
          <div className="rounded-xl border border-dashed border-border bg-muted/20 p-5 text-xs text-muted-foreground">
            Save customer access with a customer column above to launch a live preview with a real
            customer token.
          </div>
        ) : mode === 'inline' ? (
          <div className="overflow-hidden rounded-xl border border-border bg-muted/30">
            <div className="flex items-center justify-between border-b border-border bg-muted/60 px-3.5 py-2 text-xs">
              <div className="flex items-center gap-2">
                <span className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: validAccent }} />
                <span className="font-semibold">Your SaaS App</span>
                <span className="text-muted-foreground">/ Analytics</span>
              </div>
              <span className="font-mono text-[11px] text-muted-foreground">
                tenant: {selectedCustomer}
              </span>
            </div>
            <div className="p-3">
              <MeaningbaseInline
                key={`inline-${selectedCustomer}-${versionId}`}
                {...embedProps}
                className="h-[520px]"
              />
            </div>
          </div>
        ) : mode === 'drawer' ? (
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border bg-muted/20 p-4">
            <div className="space-y-1 text-xs">
              <p className="font-medium">
                Test the real slide-over Drawer ({side} edge, expandable to 760px)
              </p>
              <p className="text-muted-foreground">
                Uses a real scoped JWT for <code>{selectedCustomer}</code>. Conversation state stays
                preserved when you close and reopen.
              </p>
            </div>
            <Button type="button" onClick={() => setDrawerOpen(true)}>
              <PanelRight className="h-4 w-4" />
              Open live drawer
            </Button>
            <MeaningbaseDrawer
              key={`drawer-${selectedCustomer}-${versionId}`}
              open={drawerOpen}
              onOpenChange={setDrawerOpen}
              side={side}
              {...embedProps}
            />
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border bg-muted/20 p-4">
            <div className="space-y-1 text-xs">
              <p className="font-medium">
                Test the floating Popup launcher (bottom-{side}, docks to drawer on Expand)
              </p>
              <p className="text-muted-foreground">
                Mounts the floating “Ask AI” pill on this page using a real scoped JWT for{' '}
                <code>{selectedCustomer}</code>.
              </p>
            </div>
            <Button
              type="button"
              variant={popupMounted ? 'outline' : 'default'}
              onClick={() => setPopupMounted((prev) => !prev)}
            >
              <MessageSquare className="h-4 w-4" />
              {popupMounted ? 'Hide floating popup' : 'Launch floating popup'}
            </Button>
            {popupMounted && (
              <MeaningbasePopup
                key={`popup-${selectedCustomer}-${versionId}`}
                position={side === 'left' ? 'bottom-left' : 'bottom-right'}
                defaultOpen
                {...embedProps}
              />
            )}
          </div>
        )}
      </div>

      {/* Copy-Ready Integration Code */}
      <div className="space-y-4 border-t border-border pt-4">
        <div className="flex items-center gap-2 text-xs font-semibold">
          <Code2 className="h-3.5 w-3.5 text-primary" />
          <span>Integration code</span>
        </div>

        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-medium">1. Mint a scoped customer JWT on your backend</p>
            <div className="inline-flex rounded-md border border-border bg-background p-0.5 text-[11px]">
              {(
                [
                  ['node', 'Node.js'],
                  ['python', 'Python'],
                  ['curl', 'cURL'],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setBackendLang(id)}
                  className={cn(
                    'rounded px-2 py-0.5 font-medium',
                    backendLang === id
                      ? 'bg-primary text-primary-foreground'
                      : 'text-muted-foreground hover:text-foreground',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <CopyCodeBlock
            code={backendSnippet}
            label={`POST /v1/embed/tokens · ${backendLang.toUpperCase()}`}
          />
        </div>

        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-medium">2. Drop the {mode} embed into your frontend</p>
            <div className="inline-flex rounded-md border border-border bg-background p-0.5 text-[11px]">
              {(
                [
                  ['react', 'React'],
                  ['script', 'Script tag'],
                  ['iframe', 'Raw iframe'],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setFrontendLang(id)}
                  className={cn(
                    'rounded px-2 py-0.5 font-medium',
                    frontendLang === id
                      ? 'bg-primary text-primary-foreground'
                      : 'text-muted-foreground hover:text-foreground',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <CopyCodeBlock
            code={frontendSnippet}
            label={
              frontendLang === 'react'
                ? `@meaningbase/react · ${mode}`
                : frontendLang === 'script'
                  ? `embed.js · ${mode}`
                  : `iframe + postMessage · ${mode}`
            }
          />
        </div>
      </div>
    </div>
  )
}
