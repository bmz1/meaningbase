/**
 * @meaningbase/react — Drop-in React components for embedding meaningbase governed analytics
 * in inline, slide-over drawer, or floating popup form factors with zero runtime dependencies.
 */
import { type CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from 'react'

export type EmbedSurfaceMode = 'inline' | 'drawer' | 'popup'
export type EmbedThemeMode = 'light' | 'dark' | 'system'
export type EmbedRadius = 'none' | 'sm' | 'md' | 'lg' | 'xl'

export interface MeaningbaseEmbedProps {
  /** Base URL of your meaningbase web deployment, e.g. `https://analytics.yourcompany.com`. */
  hostUrl: string
  /** Short-lived customer JWT minted by your backend via `POST /v1/embed/tokens`. */
  token: string
  /** Published ontology version UUID. */
  versionId?: string
  theme?: EmbedThemeMode
  /** Brand hex accent color, e.g. `#4f46e5`. */
  accent?: string
  radius?: EmbedRadius
  title?: string
  welcomeTitle?: string
  welcomeMessage?: string
  placeholder?: string
  logoUrl?: string
  /** Hide SQL & technical provenance tabs from end-customers (default: true). */
  hideSql?: boolean
  /** Hide intermediate tool-call trace from end-customers (default: true). */
  hideTrace?: boolean
  hideBranding?: boolean
  starterQuestions?: ReadonlyArray<string>
  /** Invoked when the customer JWT expires so your app can mint & pass a fresh `token`. */
  onTokenExpired?: () => void
  onAnswered?: (question: string) => void
  className?: string
  style?: CSSProperties
}

function buildEmbedUrl(
  hostUrl: string,
  mode: EmbedSurfaceMode,
  props: MeaningbaseEmbedProps,
): string {
  const base = hostUrl.replace(/\/$/, '')
  const params = new URLSearchParams()
  params.set('mode', mode)
  if (props.versionId) params.set('version', props.versionId)
  if (props.theme) params.set('theme', props.theme)
  if (props.accent) params.set('accent', props.accent)
  if (props.radius) params.set('radius', props.radius)
  if (props.title) params.set('title', props.title)
  if (props.hideSql !== undefined) params.set('hideSql', String(props.hideSql))
  if (props.hideTrace !== undefined) params.set('hideTrace', String(props.hideTrace))
  if (props.hideBranding !== undefined) params.set('hideBranding', String(props.hideBranding))
  return `${base}/embed?${params.toString()}`
}

function MeaningbaseIframe({
  mode,
  expanded = false,
  onClose,
  onToggleExpand,
  ...props
}: MeaningbaseEmbedProps & {
  mode: EmbedSurfaceMode
  expanded?: boolean
  onClose?: () => void
  onToggleExpand?: (expanded: boolean) => void
}) {
  const iframeRef = useRef<HTMLIFrameElement>(null)
  const [ready, setReady] = useState(false)
  const targetOrigin = useMemo(() => {
    try {
      return new URL(props.hostUrl).origin
    } catch {
      return '*'
    }
  }, [props.hostUrl])

  const initialSrcRef = useRef<string | null>(null)
  if (initialSrcRef.current === null) {
    initialSrcRef.current = buildEmbedUrl(props.hostUrl, mode, props)
  }

  const sendInit = useCallback(() => {
    const win = iframeRef.current?.contentWindow
    if (!win) return
    win.postMessage(
      {
        type: 'meaningbase:init',
        token: props.token,
        versionId: props.versionId,
        mode,
        theme: props.theme,
        accent: props.accent,
        radius: props.radius,
        title: props.title,
        welcomeTitle: props.welcomeTitle,
        welcomeMessage: props.welcomeMessage,
        placeholder: props.placeholder,
        logoUrl: props.logoUrl,
        hideSql: props.hideSql,
        hideTrace: props.hideTrace,
        hideBranding: props.hideBranding,
        expanded,
        starterQuestions: props.starterQuestions,
      },
      targetOrigin,
    )
  }, [mode, expanded, props, targetOrigin])

  useEffect(() => {
    function onMessage(event: MessageEvent<unknown>) {
      if (event.source !== iframeRef.current?.contentWindow) return
      if (targetOrigin !== '*' && event.origin !== targetOrigin) return
      const data = event.data as { type?: string; expanded?: boolean; question?: string } | null
      if (!data || typeof data !== 'object') return
      if (data.type === 'meaningbase:ready') {
        setReady(true)
        sendInit()
      } else if (data.type === 'meaningbase:close') {
        onClose?.()
      } else if (data.type === 'meaningbase:toggle_expand' && typeof data.expanded === 'boolean') {
        onToggleExpand?.(data.expanded)
      } else if (data.type === 'meaningbase:token_expired') {
        props.onTokenExpired?.()
      } else if (data.type === 'meaningbase:answered' && typeof data.question === 'string') {
        props.onAnswered?.(data.question)
      }
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [targetOrigin, sendInit, onClose, onToggleExpand, props])

  useEffect(() => {
    if (ready) sendInit()
  }, [ready, sendInit])

  return (
    <iframe
      ref={iframeRef}
      src={initialSrcRef.current}
      title={props.title || 'meaningbase Data Assistant'}
      allow="clipboard-write"
      style={{ width: '100%', height: '100%', border: 0, display: 'block', background: 'transparent' }}
    />
  )
}

export function MeaningbaseInline({ style, className, ...props }: MeaningbaseEmbedProps) {
  return (
    <div
      className={className}
      style={{
        width: '100%',
        height: 620,
        overflow: 'hidden',
        borderRadius: 12,
        border: '1px solid rgba(15, 23, 42, 0.12)',
        ...style,
      }}
    >
      <MeaningbaseIframe {...props} mode="inline" />
    </div>
  )
}

export function MeaningbaseDrawer({
  open,
  onOpenChange,
  side = 'right',
  width = 460,
  expandedWidth = 760,
  backdrop = true,
  keepMounted = true,
  zIndex = 9999,
  ...props
}: MeaningbaseEmbedProps & {
  open: boolean
  onOpenChange: (open: boolean) => void
  side?: 'right' | 'left'
  width?: number
  expandedWidth?: number
  backdrop?: boolean
  keepMounted?: boolean
  zIndex?: number
}) {
  const [expanded, setExpanded] = useState(false)
  const [hasOpened, setHasOpened] = useState(open)

  useEffect(() => {
    if (open) setHasOpened(true)
  }, [open])

  useEffect(() => {
    if (!open) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onOpenChange(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onOpenChange])

  const panelWidth = expanded ? expandedWidth : width

  return (
    <div
      aria-hidden={!open}
      style={{
        position: 'fixed',
        inset: 0,
        zIndex,
        pointerEvents: open ? 'auto' : 'none',
        opacity: open ? 1 : 0,
        transition: 'opacity 200ms ease',
      }}
    >
      {backdrop && (
        <div
          onClick={() => onOpenChange(false)}
          style={{
            position: 'absolute',
            inset: 0,
            background: 'rgba(0, 0, 0, 0.35)',
            backdropFilter: 'blur(2px)',
          }}
        />
      )}
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={props.title || 'Data Assistant'}
        style={{
          position: 'fixed',
          top: 0,
          bottom: 0,
          [side]: 0,
          width: `min(100vw, ${panelWidth}px)`,
          background: props.theme === 'dark' ? '#0b0d12' : '#ffffff',
          boxShadow: '0 24px 60px rgba(0, 0, 0, 0.22)',
          transform: open
            ? 'translateX(0)'
            : side === 'right'
              ? 'translateX(100%)'
              : 'translateX(-100%)',
          transition: 'transform 240ms cubic-bezier(0.16, 1, 0.3, 1), width 220ms ease',
        }}
      >
        {(open || (keepMounted && hasOpened)) && (
          <MeaningbaseIframe
            {...props}
            mode="drawer"
            expanded={expanded}
            onClose={() => onOpenChange(false)}
            onToggleExpand={setExpanded}
          />
        )}
      </aside>
    </div>
  )
}

export function MeaningbasePopup({
  position = 'bottom-right',
  launcherLabel = 'Ask AI',
  defaultOpen = false,
  zIndex = 9999,
  ...props
}: MeaningbaseEmbedProps & {
  position?: 'bottom-right' | 'bottom-left'
  launcherLabel?: string
  defaultOpen?: boolean
  zIndex?: number
}) {
  const [open, setOpen] = useState(defaultOpen)
  const [docked, setDocked] = useState(false)
  const [hasOpened, setHasOpened] = useState(defaultOpen)
  const side = position === 'bottom-left' ? 'left' : 'right'

  useEffect(() => {
    if (open) setHasOpened(true)
  }, [open])

  return (
    <>
      {open && docked && (
        <div
          onClick={() => setOpen(false)}
          style={{
            position: 'fixed',
            inset: 0,
            zIndex: zIndex - 1,
            background: 'rgba(0, 0, 0, 0.3)',
            backdropFilter: 'blur(2px)',
          }}
        />
      )}
      <div
        role="dialog"
        aria-hidden={!open}
        style={{
          position: 'fixed',
          zIndex,
          overflow: 'hidden',
          background: props.theme === 'dark' ? '#0b0d12' : '#ffffff',
          boxShadow: '0 24px 60px rgba(0, 0, 0, 0.22)',
          transition: 'all 220ms cubic-bezier(0.16, 1, 0.3, 1)',
          opacity: open ? 1 : 0,
          pointerEvents: open ? 'auto' : 'none',
          transform: open ? 'translateY(0) scale(1)' : 'translateY(12px) scale(0.96)',
          ...(docked
            ? {
                top: 0,
                bottom: 0,
                [side]: 0,
                width: 'min(100vw, 540px)',
                height: '100dvh',
                borderRadius: 0,
              }
            : {
                bottom: 76,
                [side]: 20,
                width: 'min(calc(100vw - 24px), 420px)',
                height: 'min(78dvh, 640px)',
                borderRadius: 16,
              }),
        }}
      >
        {(open || hasOpened) && (
          <MeaningbaseIframe
            {...props}
            mode={docked ? 'drawer' : 'popup'}
            expanded={docked}
            onClose={() => setOpen(false)}
            onToggleExpand={setDocked}
          />
        )}
      </div>
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        style={{
          position: 'fixed',
          bottom: 20,
          [side]: 20,
          zIndex,
          background: props.accent || '#4f46e5',
          color: '#ffffff',
          border: 0,
          borderRadius: 9999,
          padding: '10px 18px',
          fontSize: 14,
          fontWeight: 600,
          cursor: 'pointer',
          boxShadow: '0 10px 30px rgba(0, 0, 0, 0.18)',
        }}
      >
        {open ? 'Close' : launcherLabel}
      </button>
    </>
  )
}
