import { Sparkles, X } from 'lucide-react'
import { type CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  type EmbedAppearanceConfig,
  type EmbedSurfaceMode,
  type MeaningbaseEmbedEvent,
  type MeaningbaseHostMessage,
  contrastForegroundFor,
  sanitizeHexColor,
} from '~/lib/embed-theme'
import { cn } from '~/lib/utils'

export interface MeaningbaseEmbedBaseProps extends Omit<
  EmbedAppearanceConfig,
  'mode' | 'expanded'
> {
  /** Base URL of the meaningbase web app (defaults to current origin). */
  hostUrl?: string
  /** Short-lived customer JWT minted by your backend via `POST /v1/embed/tokens`. */
  token: string
  /** Published ontology version ID. */
  versionId?: string
  /** Called when the embed signals the JWT expired so your app can mint & pass a fresh token. */
  onTokenExpired?: () => void
  /** Called whenever a customer receives an answered query. */
  onAnswered?: (question: string) => void
  /** Extra CSS classes on the outer container. */
  className?: string
  style?: CSSProperties
}

function buildEmbedIframeSrc(
  hostUrl: string | undefined,
  mode: EmbedSurfaceMode,
  props: {
    versionId?: string
    theme?: string
    accent?: string
    radius?: string
    title?: string
    hideSql?: boolean
    hideTrace?: boolean
    hideBranding?: boolean
  },
): string {
  const base = (hostUrl || (typeof window !== 'undefined' ? window.location.origin : '')).replace(
    /\/$/,
    '',
  )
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

function resolveTargetOrigin(hostUrl?: string): string {
  if (hostUrl) {
    try {
      return new URL(hostUrl).origin
    } catch {
      return '*'
    }
  }
  return typeof window !== 'undefined' ? window.location.origin : '*'
}

/** Shared iframe frame with secure `postMessage` token handoff & live config syncing. */
function MeaningbaseFrame({
  hostUrl,
  mode,
  token,
  versionId,
  theme = 'light',
  accent,
  radius = 'md',
  title,
  welcomeTitle,
  welcomeMessage,
  placeholder,
  logoUrl,
  hideSql = true,
  hideTrace = true,
  hideBranding = false,
  expanded = false,
  starterQuestions,
  onClose,
  onToggleExpand,
  onTokenExpired,
  onAnswered,
  className,
}: MeaningbaseEmbedBaseProps & {
  mode: EmbedSurfaceMode
  expanded?: boolean
  onClose?: () => void
  onToggleExpand?: (expanded: boolean) => void
}) {
  const iframeRef = useRef<HTMLIFrameElement>(null)
  const [ready, setReady] = useState(false)
  const targetOrigin = useMemo(() => resolveTargetOrigin(hostUrl), [hostUrl])

  // Keep the initial iframe URL stable so live appearance changes stream via postMessage without resetting chat history.
  const initialSrcRef = useRef<string | null>(null)
  if (initialSrcRef.current === null) {
    initialSrcRef.current = buildEmbedIframeSrc(hostUrl, mode, {
      versionId,
      theme,
      accent,
      radius,
      title,
      hideSql,
      hideTrace,
      hideBranding,
    })
  }

  const postToFrame = useCallback(
    (msg: MeaningbaseHostMessage) => {
      const win = iframeRef.current?.contentWindow
      if (!win) return
      win.postMessage(msg, targetOrigin)
    },
    [targetOrigin],
  )

  const latestInitRef = useRef<MeaningbaseHostMessage>({
    type: 'meaningbase:init',
    token,
    versionId,
    mode,
    theme,
    accent,
    radius,
    title,
    welcomeTitle,
    welcomeMessage,
    placeholder,
    logoUrl,
    hideSql,
    hideTrace,
    hideBranding,
    expanded,
    starterQuestions,
  })
  latestInitRef.current = {
    type: 'meaningbase:init',
    token,
    versionId,
    mode,
    theme,
    accent,
    radius,
    title,
    welcomeTitle,
    welcomeMessage,
    placeholder,
    logoUrl,
    hideSql,
    hideTrace,
    hideBranding,
    expanded,
    starterQuestions,
  }

  useEffect(() => {
    function onMessage(event: MessageEvent<unknown>) {
      if (event.source !== iframeRef.current?.contentWindow) return
      if (targetOrigin !== '*' && event.origin !== targetOrigin) return
      const data = event.data as Partial<MeaningbaseEmbedEvent> | null
      if (!data || typeof data !== 'object' || typeof data.type !== 'string') return

      if (data.type === 'meaningbase:ready') {
        setReady(true)
        postToFrame(latestInitRef.current)
      } else if (data.type === 'meaningbase:close') {
        onClose?.()
      } else if (data.type === 'meaningbase:toggle_expand' && typeof data.expanded === 'boolean') {
        onToggleExpand?.(data.expanded)
      } else if (data.type === 'meaningbase:token_expired') {
        onTokenExpired?.()
      } else if (data.type === 'meaningbase:answered' && typeof data.question === 'string') {
        onAnswered?.(data.question)
      }
    }

    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [targetOrigin, postToFrame, onClose, onToggleExpand, onTokenExpired, onAnswered])

  // Stream token refreshes & config updates to the mounted iframe without reloading it
  useEffect(() => {
    if (!ready) return
    postToFrame({
      type: 'meaningbase:init',
      token,
      versionId,
      mode,
      theme,
      accent,
      radius,
      title,
      welcomeTitle,
      welcomeMessage,
      placeholder,
      logoUrl,
      hideSql,
      hideTrace,
      hideBranding,
      expanded,
      starterQuestions,
    })
  }, [
    ready,
    postToFrame,
    token,
    versionId,
    mode,
    theme,
    accent,
    radius,
    title,
    welcomeTitle,
    welcomeMessage,
    placeholder,
    logoUrl,
    hideSql,
    hideTrace,
    hideBranding,
    expanded,
    starterQuestions,
  ])

  return (
    <iframe
      ref={iframeRef}
      src={initialSrcRef.current}
      title={title || 'meaningbase Data Assistant'}
      allow="clipboard-write"
      className={cn('h-full w-full border-0 bg-transparent', className)}
    />
  )
}

/** Frameless inline analytics surface that drops directly into any page section or tab. */
export function MeaningbaseInline({ className, style, ...props }: MeaningbaseEmbedBaseProps) {
  return (
    <div
      style={style}
      className={cn(
        'h-[620px] w-full overflow-hidden rounded-xl border border-border bg-background shadow-xs',
        className,
      )}
    >
      <MeaningbaseFrame {...props} mode="inline" />
    </div>
  )
}

/**
 * World-class slide-over Drawer embed:
 * - Slides smoothly from the right or left edge with backdrop blur.
 * - Supports expanding from compact drawer (460px) to wide analyst view (760px) for rich charts.
 * - Keeps the iframe mounted when closed (`keepMounted`) so users never lose chat state.
 */
export function MeaningbaseDrawer({
  open,
  onOpenChange,
  side = 'right',
  width = 460,
  expandedWidth = 760,
  backdrop = true,
  keepMounted = true,
  closeOnEscape = true,
  className,
  ...props
}: MeaningbaseEmbedBaseProps & {
  open: boolean
  onOpenChange: (open: boolean) => void
  side?: 'right' | 'left'
  width?: number
  expandedWidth?: number
  backdrop?: boolean
  keepMounted?: boolean
  closeOnEscape?: boolean
}) {
  const [expanded, setExpanded] = useState(false)
  const [hasOpened, setHasOpened] = useState(open)

  useEffect(() => {
    if (open) setHasOpened(true)
  }, [open])

  useEffect(() => {
    if (!open || !closeOnEscape) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onOpenChange(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, closeOnEscape, onOpenChange])

  const shouldRenderFrame = open || (keepMounted && hasOpened)
  const panelWidth = expanded ? expandedWidth : width

  return (
    <div
      aria-hidden={!open}
      className={cn(
        'fixed inset-0 z-50 transition-opacity duration-200',
        open ? 'pointer-events-auto opacity-100' : 'pointer-events-none opacity-0',
      )}
    >
      {backdrop && (
        <div
          onClick={() => onOpenChange(false)}
          className="absolute inset-0 bg-black/35 backdrop-blur-[2px] transition-opacity"
        />
      )}

      <aside
        role="dialog"
        aria-modal="true"
        aria-label={props.title || 'Data Assistant'}
        style={{ width: `min(100vw, ${panelWidth}px)` }}
        className={cn(
          'fixed inset-y-0 z-10 flex flex-col border-border bg-background shadow-2xl transition-[transform,width] duration-250 ease-out',
          side === 'right' ? 'right-0 border-l' : 'left-0 border-r',
          open ? 'translate-x-0' : side === 'right' ? 'translate-x-full' : '-translate-x-full',
          className,
        )}
      >
        {shouldRenderFrame && (
          <MeaningbaseFrame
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

/**
 * World-class floating Popover / Launcher widget:
 * - Anchors a branded launcher pill at bottom-right or bottom-left.
 * - Clicking Expand promotes the popup seamlessly into a full-height slide-over Drawer
 *   without reloading the iframe or losing the conversation.
 */
export function MeaningbasePopup({
  position = 'bottom-right',
  launcherLabel = 'Ask AI',
  defaultOpen = false,
  open: controlledOpen,
  onOpenChange,
  className,
  ...props
}: MeaningbaseEmbedBaseProps & {
  position?: 'bottom-right' | 'bottom-left'
  launcherLabel?: string
  defaultOpen?: boolean
  open?: boolean
  onOpenChange?: (open: boolean) => void
}) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen)
  const [dockedAsDrawer, setDockedAsDrawer] = useState(false)
  const open = controlledOpen ?? uncontrolledOpen
  const setOpen = useCallback(
    (next: boolean) => {
      if (controlledOpen === undefined) setUncontrolledOpen(next)
      onOpenChange?.(next)
    },
    [controlledOpen, onOpenChange],
  )
  const [hasOpened, setHasOpened] = useState(open)

  useEffect(() => {
    if (open) setHasOpened(true)
  }, [open])

  useEffect(() => {
    if (!open) return
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') setOpen(false)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, setOpen])

  const accentHex = sanitizeHexColor(props.accent) ?? '#4f46e5'
  const accentFg = contrastForegroundFor(accentHex)
  const side = position === 'bottom-left' ? 'left' : 'right'

  return (
    <>
      {/* Backdrop only when promoted to full-height Drawer */}
      {open && dockedAsDrawer && (
        <div
          onClick={() => setOpen(false)}
          className="fixed inset-0 z-40 bg-black/30 backdrop-blur-[2px]"
        />
      )}

      {/* Floating Panel (seamlessly morphs between Popup card and full-height Drawer!) */}
      <div
        role="dialog"
        aria-label={props.title || 'Data Assistant'}
        aria-hidden={!open}
        className={cn(
          'fixed z-50 overflow-hidden border border-border bg-background shadow-2xl transition-all duration-250 ease-out',
          dockedAsDrawer
            ? cn(
                'inset-y-0 w-[min(100vw,540px)] rounded-none',
                side === 'right' ? 'right-0 border-l' : 'left-0 border-r',
              )
            : cn(
                'bottom-20 h-[min(78dvh,640px)] w-[min(calc(100vw-1.5rem),420px)] rounded-2xl',
                side === 'right' ? 'right-5' : 'left-5',
              ),
          open
            ? 'pointer-events-auto translate-y-0 scale-100 opacity-100'
            : 'pointer-events-none translate-y-3 scale-95 opacity-0',
          className,
        )}
      >
        {(open || hasOpened) && (
          <MeaningbaseFrame
            {...props}
            mode={dockedAsDrawer ? 'drawer' : 'popup'}
            expanded={dockedAsDrawer}
            onClose={() => setOpen(false)}
            onToggleExpand={setDockedAsDrawer}
          />
        )}
      </div>

      {/* Floating Branded Launcher Pill */}
      <button
        type="button"
        onClick={() => setOpen(!open)}
        style={{ backgroundColor: accentHex, color: accentFg }}
        aria-expanded={open}
        aria-label={open ? 'Close data assistant' : launcherLabel}
        className={cn(
          'fixed bottom-5 z-50 inline-flex items-center gap-2 rounded-full px-4 py-2.5 text-sm font-semibold shadow-lg transition-all hover:brightness-110 active:scale-95',
          side === 'right' ? 'right-5' : 'left-5',
        )}
      >
        {open ? (
          <>
            <X className="h-4 w-4" aria-hidden="true" />
            <span>Close</span>
          </>
        ) : (
          <>
            <Sparkles className="h-4 w-4" aria-hidden="true" />
            <span>{launcherLabel}</span>
          </>
        )}
      </button>
    </>
  )
}
